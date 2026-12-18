import { fireEvent, render, screen, waitFor } from '@testing-library/react'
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

function stubFetch(response: Response = Response.json({ call_id: 'c1', status: 'answered', answers: [] })) {
  const fetchMock = vi.fn(() => Promise.resolve(response))
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

test('single-select questions are radio groups and multi-select ones checkbox groups', () => {
  render(<QuestionCard question={pending} agentLabel="task_analyzer" onAnswered={vi.fn()} />)
  const color = screen.getByRole('radiogroup', { name: 'Which color?' })
  expect(color).toBeInTheDocument()
  expect(screen.getByRole('radio', { name: /Blue/ })).toBeInTheDocument()
  expect(screen.getByRole('group', { name: 'Which parts?' })).toBeInTheDocument()
  expect(screen.getAllByRole('checkbox')).toHaveLength(3)
  expect(screen.getAllByRole('textbox')).toHaveLength(2)
})

test('submit is blocked until every question has a choice or text', () => {
  render(<QuestionCard question={pending} agentLabel="task_analyzer" onAnswered={vi.fn()} />)
  const submit = screen.getByRole('button', { name: 'Send answer' })
  expect(submit).toBeDisabled()
  fireEvent.click(screen.getByRole('radio', { name: /Red/ }))
  expect(submit).toBeDisabled()
  fireEvent.change(screen.getAllByRole('textbox')[1], { target: { value: 'all of it' } })
  expect(submit).toBeEnabled()
})

test('sends the chosen options and notes, then reports the answer', async () => {
  const fetchMock = stubFetch()
  const onAnswered = vi.fn()
  render(<QuestionCard question={pending} agentLabel="task_analyzer" onAnswered={onAnswered} />)
  fireEvent.click(screen.getByRole('radio', { name: /Blue/ }))
  fireEvent.change(screen.getAllByRole('textbox')[0], { target: { value: 'light' } })
  fireEvent.click(screen.getByRole('checkbox', { name: 'Docs' }))
  fireEvent.click(screen.getByRole('checkbox', { name: 'API' }))
  fireEvent.click(screen.getByRole('button', { name: 'Send answer' }))
  await waitFor(() => expect(onAnswered).toHaveBeenCalledWith('c1'))
  expect(fetchMock).toHaveBeenCalledWith(
    '/api/questions/c1/answer',
    expect.objectContaining({
      method: 'POST',
      body: JSON.stringify({ answers: [{ choices: [1], text: 'light' }, { choices: [0, 2], text: null }] }),
    }),
  )
})

test('the form submits from the keyboard with Enter in a text field', async () => {
  stubFetch()
  const onAnswered = vi.fn()
  render(<QuestionCard question={pending} agentLabel="task_analyzer" onAnswered={onAnswered} />)
  const [first, second] = screen.getAllByRole('textbox')
  fireEvent.change(first, { target: { value: 'green' } })
  fireEvent.change(second, { target: { value: 'none' } })
  fireEvent.submit(second.closest('form')!)
  await waitFor(() => expect(onAnswered).toHaveBeenCalledWith('c1'))
})

test('shows the server error and keeps the card when the answer is refused', async () => {
  stubFetch(Response.json({ error: { code: 'not_found', message: 'question not found' } }, { status: 404 }))
  const onAnswered = vi.fn()
  render(<QuestionCard question={pending} agentLabel="task_analyzer" onAnswered={onAnswered} />)
  fireEvent.click(screen.getByRole('radio', { name: /Red/ }))
  fireEvent.click(screen.getByRole('checkbox', { name: 'Web' }))
  fireEvent.click(screen.getByRole('button', { name: 'Send answer' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('question not found')
  expect(onAnswered).not.toHaveBeenCalled()
})
