import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { setPref } from '../../state/prefs'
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
  expect(fetchMock).not.toHaveBeenCalledWith('/api/sessions/s1/messages', expect.anything())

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
  expect(screen.getByText('Reasoning', { selector: 'summary' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Approve' })).toBeInTheDocument()
})

function deferred<T>() {
  let resolve: (value: T) => void = () => {}
  const promise = new Promise<T>((r) => (resolve = r))
  return { promise, resolve }
}

test('messages sent during a turn queue and go out one at a time after it ends', async () => {
  // Condition: the first send is still running; two more are typed.
  // Expected: both show as queued; each posts only after the previous request ends.
  const turns = [deferred<Response>(), deferred<Response>(), deferred<Response>()]
  const posts: string[] = []
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url.endsWith('/messages') && init?.method === 'POST') {
      posts.push(String(init.body))
      return turns[posts.length - 1].promise
    }
    return Promise.resolve(Response.json([]))
  }))
  render(<ChatView sessionId="s1" state={initialSessionState()} dispatch={vi.fn()} />)
  const input = screen.getByRole('textbox', { name: 'Message' })
  for (const text of ['one', 'two', 'three']) {
    fireEvent.change(input, { target: { value: text } })
    fireEvent.keyDown(input, { key: 'Enter' })
  }
  const queued = screen.getByRole('region', { name: 'Queued messages' })
  expect(queued).toHaveTextContent('two')
  expect(queued).toHaveTextContent('three')
  expect(posts).toEqual(['{"text":"one"}'])
  turns[0].resolve(Response.json({ reply: 'ok', main_id: 'm1' }))
  await waitFor(() => expect(posts).toEqual(['{"text":"one"}', '{"text":"two"}']))
  turns[1].resolve(Response.json({ reply: 'ok', main_id: 'm1' }))
  await waitFor(() => expect(posts).toHaveLength(3))
})

test('a failed send puts the text back in the composer with Retry', async () => {
  let calls = 0
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url.endsWith('/messages') && init?.method === 'POST') {
      calls += 1
      return calls === 1 ? Promise.reject(new TypeError('offline')) : Promise.resolve(Response.json({ reply: 'ok', main_id: 'm1' }))
    }
    return Promise.resolve(Response.json([]))
  }))
  render(<ChatView sessionId="s-fail" state={initialSessionState()} dispatch={vi.fn()} />)
  const input = screen.getByRole('textbox', { name: 'Message' })
  fireEvent.change(input, { target: { value: 'keep me' } })
  fireEvent.keyDown(input, { key: 'Enter' })
  expect(await screen.findByText(/Not sent: Cannot reach the TinyCUA server/)).toBeInTheDocument()
  expect(input).toHaveValue('keep me')
  fireEvent.click(screen.getByRole('button', { name: 'Retry' }))
  await waitFor(() => expect(calls).toBe(2))
  expect(input).toHaveValue('')
})

test('the detail setting from Settings opens reasoning without a header switch', () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(Response.json([]))))
  const state = {
    ...initialSessionState(),
    mainId: 'm1',
    live: { m1: [{ kind: 'text' as const, content: 'reply', reasoning: 'why' }] },
  }
  render(<ChatView sessionId="s1" state={state} dispatch={vi.fn()} />)
  const details = () => screen.getByText('Reasoning', { selector: 'summary' }).closest('details') as HTMLDetailsElement
  expect(screen.queryByRole('radiogroup', { name: 'Conversation detail' })).not.toBeInTheDocument()
  expect(details().open).toBe(false)
  act(() => setPref('detail', 'reasoning'))
  expect(details().open).toBe(true)
  localStorage.clear()
})
