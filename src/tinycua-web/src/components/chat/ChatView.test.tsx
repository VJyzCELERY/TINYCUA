import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { setPref } from '../../state/prefs'
import { initialSessionState, type SessionState } from '../../state/session'
import type { AgentSummary } from '../../api/types'
import { ChatView } from './ChatView'

afterEach(() => vi.unstubAllGlobals())

test('Enter sends the message; Shift+Enter does not', async () => {
  // Condition: user types and presses Shift+Enter, then Enter.
  // Expected: one POST with the text; optimistic + main id dispatched; input cleared.
  const fetchMock = vi.fn((url: string) =>
    Promise.resolve(Response.json(url.endsWith('/messages') ? { reply: 'ok', main_id: 'm1' } : [])),
  )
  vi.stubGlobal('fetch', fetchMock)
  const dispatch = vi.fn()
  render(<ChatView sessionId="s1" state={initialSessionState()} dispatch={dispatch} />)

  const input = screen.getByRole('textbox', { name: 'Message' })
  fireEvent.change(input, { target: { value: 'build it' } })
  fireEvent.keyDown(input, { key: 'Enter', shiftKey: true })
  expect(fetchMock).not.toHaveBeenCalledWith('/api/sessions/s1/messages', expect.anything())

  fireEvent.keyDown(input, { key: 'Enter' })
  expect(dispatch).toHaveBeenCalledWith({ type: 'send', text: 'build it', after: -1 })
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

test('Stop holds every running worker while main is idle', async () => {
  // Condition: main is done; one worker runs and one is already held.
  // Expected: Stop pauses (holds) only the running worker and does not interrupt main.
  const fetchMock = vi.fn((url: string) =>
    Promise.resolve(Response.json(url.endsWith('/control') ? { id: 'w1', status: 'paused', hold: true } : [])),
  )
  vi.stubGlobal('fetch', fetchMock)
  const worker = (id: string, status: string, hold: boolean) =>
    ({ id, role: 'information_digester', status, hold, parent_id: 'm1' }) as unknown as AgentSummary
  const base = initialSessionState()
  const state: SessionState = {
    ...base,
    mainId: 'm1',
    agentOrder: ['m1', 'w1', 'w2'],
    agents: {
      m1: { id: 'm1', role: 'main', status: 'done', hold: false, parent_id: null } as unknown as AgentSummary,
      w1: worker('w1', 'running', false),
      w2: worker('w2', 'paused', true),
    },
  }
  render(<ChatView sessionId="s1" state={state} dispatch={vi.fn()} />)
  const now = vi.spyOn(performance, 'now').mockReturnValue(performance.now() + 1000)
  fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
  now.mockRestore()
  await waitFor(() =>
    expect(fetchMock).toHaveBeenCalledWith('/api/agents/w1/control', expect.objectContaining({ body: '{"action":"pause"}' })),
  )
  expect(fetchMock).not.toHaveBeenCalledWith('/api/agents/w2/control', expect.anything())
  expect(fetchMock).not.toHaveBeenCalledWith('/api/sessions/s1/interrupt', expect.anything())
})

test('a first message already in the history is shown once', async () => {
  // Condition: the first message was sent and its turn still runs, and the
  // history fetched meanwhile already holds it (regression: it showed twice).
  // Expected: the message appears once.
  const fetchMock = vi.fn((url: string) =>
    Promise.resolve(Response.json(url === '/api/agents/m1/messages' ? [{ role: 'user', content: 'hi', seq: 0 }] : [])),
  )
  vi.stubGlobal('fetch', fetchMock)
  const state: SessionState = { ...initialSessionState(), mainId: 'm1', pendingUser: ['hi'], pendingAfter: -1, sending: 1 }
  render(<ChatView sessionId="s1" state={state} dispatch={vi.fn()} />)

  await waitFor(() => expect(fetchMock).toHaveBeenCalledWith('/api/agents/m1/messages', expect.anything()))
  await waitFor(() => expect(screen.getAllByText('hi')).toHaveLength(1))
})

/** A session where each of `askers` waits on its own question. */
function askingState(askers: string[], mainStatus = 'awaiting_approval'): SessionState {
  const agent = (id: string, role: string, status: string) =>
    ({ id, role, status, hold: false, parent_id: role === 'main' ? null : 'm1' }) as unknown as AgentSummary
  return {
    ...initialSessionState(),
    mainId: 'm1',
    agentOrder: ['m1', 't1'],
    agents: {
      m1: agent('m1', 'main', askers.includes('m1') ? 'awaiting_approval' : mainStatus),
      t1: agent('t1', 'task_analyzer', askers.includes('t1') ? 'awaiting_approval' : 'done'),
    },
    questions: Object.fromEntries(
      askers.map((id, n) => [
        `call-${id}`,
        {
          call_id: `call-${id}`,
          agent_run_id: id,
          created_at: n,
          questions: [{ question: `Which one, ${id}?`, multi_select: false, options: [{ label: 'A' }, { label: 'B' }] }],
        },
      ]),
    ) as SessionState['questions'],
  }
}

const messageBox = () => screen.queryByRole('textbox', { name: 'Message' })

test.each([
  ['main', ['m1'], 'running'],
  ['a subagent while main runs', ['t1'], 'running'],
  ['a subagent while main is idle', ['t1'], 'done'],
])('the chat box is hidden while %s asks and returns with its draft', (_who, askers, mainStatus) => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(Response.json([]))))
  const view = (state: SessionState) => <ChatView sessionId="s-ask" state={state} dispatch={vi.fn()} />
  const { rerender } = render(view(askingState([], mainStatus)))
  fireEvent.change(messageBox()!, { target: { value: 'half written' } })

  rerender(view(askingState(askers, mainStatus)))
  expect(messageBox()).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Send answer' })).toBeInTheDocument()

  rerender(view(askingState([], mainStatus)))
  expect(messageBox()).toHaveValue('half written')
  localStorage.clear()
})

test('the chat box stays hidden until the last question closes', () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(Response.json([]))))
  const view = (state: SessionState) => <ChatView sessionId="s1" state={state} dispatch={vi.fn()} />
  const { rerender } = render(view(askingState(['m1', 't1'])))
  expect(messageBox()).not.toBeInTheDocument()
  rerender(view(askingState(['t1'], 'running')))
  expect(messageBox()).not.toBeInTheDocument()
  rerender(view(askingState([], 'running')))
  expect(messageBox()).toBeInTheDocument()
})

test('Stop still interrupts main while it asks', async () => {
  const fetchMock = vi.fn(() => Promise.resolve(Response.json([])))
  vi.stubGlobal('fetch', fetchMock)
  render(<ChatView sessionId="s1" state={askingState(['m1'])} dispatch={vi.fn()} />)
  fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
  await waitFor(() => expect(fetchMock).toHaveBeenCalledWith('/api/sessions/s1/interrupt', expect.anything()))
})

test('a queued message waits until the question closes', async () => {
  // Condition: a message is queued during main's turn; the turn ends while a subagent asks.
  // Expected: nothing is posted until the question closes, then the message goes out.
  const posts: string[] = []
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
    if (url.endsWith('/messages') && init?.method === 'POST') {
      posts.push(String(init.body))
      return Promise.resolve(Response.json({ reply: 'ok', main_id: 'm1' }))
    }
    return Promise.resolve(Response.json([]))
  }))
  const view = (state: SessionState) => <ChatView sessionId="s-queue" state={state} dispatch={vi.fn()} />
  const { rerender } = render(view(askingState([], 'running')))
  fireEvent.change(messageBox()!, { target: { value: 'later' } })
  fireEvent.keyDown(messageBox()!, { key: 'Enter' })

  rerender(view(askingState(['t1'], 'done')))
  await act(async () => {})
  expect(screen.getByRole('region', { name: 'Queued messages' })).toHaveTextContent('later')
  expect(posts).toEqual([])

  rerender(view(askingState([], 'done')))
  await waitFor(() => expect(posts).toEqual(['{"text":"later"}']))
})

test('a failed message cannot be retried into an open question', async () => {
  vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) =>
    url.endsWith('/messages') && init?.method === 'POST'
      ? Promise.reject(new TypeError('offline'))
      : Promise.resolve(Response.json([])),
  ))
  const view = (state: SessionState) => <ChatView sessionId="s-retry" state={state} dispatch={vi.fn()} />
  const { rerender } = render(view(askingState([], 'done')))
  fireEvent.change(messageBox()!, { target: { value: 'hi' } })
  fireEvent.keyDown(messageBox()!, { key: 'Enter' })
  expect(await screen.findByRole('button', { name: 'Retry' })).toBeInTheDocument()
  rerender(view(askingState(['m1'])))
  expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
  localStorage.clear()
})

test('focus moves from the chat box to the question and back', () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(Response.json([]))))
  const view = (state: SessionState) => <ChatView sessionId="s1" state={state} dispatch={vi.fn()} />
  const { rerender } = render(view(askingState([], 'running')))
  messageBox()!.focus()
  rerender(view(askingState(['m1'])))
  expect(screen.getByRole('region', { name: /^Question from/ })).toHaveFocus()
  rerender(view(askingState([], 'running')))
  expect(messageBox()).toHaveFocus()
})
