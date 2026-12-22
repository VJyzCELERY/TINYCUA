import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import type { PendingQuestion } from '../../api/types'
import { QuestionCard } from './QuestionCard'

afterEach(() => vi.unstubAllGlobals())

const pending: PendingQuestion = {
  call_id: 'c1',
  agent_run_id: 'ta1',
  created_at: 1,
  questions: [
    { question: 'Which color?', multi_select: false, options: [{ label: 'Red' }, { label: 'Blue', description: 'calm' }] },
    { question: 'Which parts?', multi_select: true, options: [{ label: 'API' }, { label: 'Web' }, { label: 'Docs' }] },
  ],
}

function stubFetch(response: Response = Response.json({ call_id: 'c1', status: 'answered' })) {
  const fetchMock = vi.fn((_url: string, _init: RequestInit) => Promise.resolve(response))
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function show() {
  const onAnswered = vi.fn()
  render(<QuestionCard question={pending} agentLabel="task_analyzer" onAnswered={onAnswered} />)
  return onAnswered
}

const sent = (fetchMock: ReturnType<typeof stubFetch>) => JSON.parse(String(fetchMock.mock.calls[0][1].body))
const click = (role: string, name: string | RegExp) => fireEvent.click(screen.getByRole(role, { name }))
const type = (name: string | RegExp, value: string) =>
  fireEvent.change(screen.getByRole('textbox', { name }), { target: { value } })

test('the own answer is one more radio or checkbox next to the options', () => {
  show()
  const color = screen.getByRole('radiogroup', { name: 'Which color?' })
  expect(within(color).getAllByRole('radio')).toHaveLength(3)
  const parts = screen.getByRole('group', { name: 'Which parts?' })
  expect(within(parts).getAllByRole('checkbox')).toHaveLength(4)
})

test('submit is blocked until every question has a choice or a written own answer', () => {
  show()
  const submit = screen.getByRole('button', { name: 'Send answer' })
  expect(submit).toBeDisabled()
  click('radio', /Red/)
  expect(submit).toBeDisabled()
  click('checkbox', 'Your own answer for: Which parts?')
  expect(submit).toBeDisabled()
  type('Your own answer text for: Which parts?', 'all of it')
  expect(submit).toBeEnabled()
})

test('sends a note per chosen option and the own answer', async () => {
  const fetchMock = stubFetch()
  const onAnswered = show()
  click('button', 'Add note for Blue')
  expect(screen.getByRole('radio', { name: /Blue/ })).toBeChecked()
  type('Note for Blue', 'light')
  click('checkbox', 'Docs')
  click('button', 'Add note for API')
  type('Note for API', 'v2 only')
  type('Your own answer text for: Which parts?', 'CLI')
  expect(screen.getByRole('checkbox', { name: /own answer/ })).toBeChecked()
  click('button', 'Send answer')
  await waitFor(() => expect(onAnswered).toHaveBeenCalledWith('c1'))
  expect(fetchMock.mock.calls[0][0]).toBe('/api/questions/c1/answer')
  expect(sent(fetchMock)).toEqual({
    answers: [
      { choices: [1], notes: { 1: 'light' }, text: null },
      { choices: [0, 2], notes: { 0: 'v2 only' }, text: 'CLI' },
    ],
  })
})

test('on a single-select question the own answer and the options replace each other', async () => {
  const fetchMock = stubFetch()
  const onAnswered = show()
  click('button', 'Add note for Red')
  type('Note for Red', 'dark')
  type('Your own answer text for: Which color?', 'green')
  expect(screen.getByRole('radio', { name: /Red/ })).not.toBeChecked()
  expect(screen.queryByRole('textbox', { name: 'Note for Red' })).toBeNull()
  click('radio', /Blue/)
  expect(screen.getByRole('radio', { name: /own answer/ })).not.toBeChecked()
  click('checkbox', 'Web')
  click('button', 'Send answer')
  await waitFor(() => expect(onAnswered).toHaveBeenCalled())
  // The unsent drafts (Red's note, "green") are left out.
  expect(sent(fetchMock).answers[0]).toEqual({ choices: [1], notes: {}, text: null })
})

test('the form submits from the keyboard with Enter in a text field', async () => {
  stubFetch()
  const onAnswered = show()
  type('Your own answer text for: Which color?', 'green')
  type('Your own answer text for: Which parts?', 'none')
  fireEvent.submit(screen.getByRole('textbox', { name: /Which parts/ }).closest('form')!)
  await waitFor(() => expect(onAnswered).toHaveBeenCalledWith('c1'))
})

test('Skip declines without any answer', async () => {
  const fetchMock = stubFetch()
  const onAnswered = show()
  click('button', 'Skip')
  await waitFor(() => expect(onAnswered).toHaveBeenCalledWith('c1'))
  expect(sent(fetchMock)).toEqual({ declined: true })
})

test('Answer in chat sends one free reply to the asking agent', async () => {
  const fetchMock = stubFetch()
  const onAnswered = show()
  click('button', 'Answer in chat')
  expect(screen.queryByRole('radio')).toBeNull()
  expect(screen.getByText('Which color?')).toBeInTheDocument()
  const box = screen.getByRole('textbox', { name: 'Reply to task_analyzer' })
  expect(box).toHaveFocus()
  expect(screen.getByRole('button', { name: 'Send reply' })).toBeDisabled()
  fireEvent.change(box, { target: { value: ' blue, API only ' } })
  fireEvent.keyDown(box, { key: 'Enter', shiftKey: true })
  expect(fetchMock).not.toHaveBeenCalled()
  fireEvent.keyDown(box, { key: 'Enter' })
  await waitFor(() => expect(onAnswered).toHaveBeenCalledWith('c1'))
  expect(sent(fetchMock)).toEqual({ reply: 'blue, API only' })
})

test('going back from the chat reply keeps the choices', () => {
  show()
  click('radio', /Red/)
  click('button', 'Answer in chat')
  click('button', 'Back to options')
  expect(screen.getByRole('radio', { name: /Red/ })).toBeChecked()
})

test('shows the server error and keeps the card when the answer is refused', async () => {
  stubFetch(Response.json({ error: { code: 'not_found', message: 'question not found' } }, { status: 404 }))
  const onAnswered = show()
  click('radio', /Red/)
  click('checkbox', 'Web')
  click('button', 'Send answer')
  expect(await screen.findByRole('alert')).toHaveTextContent('question not found')
  expect(onAnswered).not.toHaveBeenCalled()
})
