import { fireEvent, render, screen } from '@testing-library/react'
import { expect, test, vi } from 'vitest'
import type { AgentSummary } from '../api/types'
import { AgentLinks } from './AgentRef'
import { Markdown } from './Markdown'

const reviewer: AgentSummary = {
  id: 'result_reviewer-a516681a',
  parent_id: null,
  worker_id: null,
  role: 'result_reviewer',
  status: 'running',
  hold: false,
  title: null,
  result: null,
  error: null,
  created_at: 0,
  ended_at: null,
  sandbox_dir: null,
  task_id: 5,
}

test('agent ids in text and inline code become chips that select the agent', () => {
  // Condition: markdown names one known agent bare and one unknown agent in backticks,
  // plus an id inside a fenced code block.
  // Expected: two chips; clicking the known one selects it; the fenced block stays text.
  const select = vi.fn()
  render(
    <AgentLinks agents={{ [reviewer.id]: reviewer }} select={select}>
      <Markdown
        text={'Ask result_reviewer-a516681a, then `task_executor-11111111`.\n\n```\nresult_reviewer-a516681a\n```'}
      />
    </AgentLinks>,
  )
  const chip = screen.getByRole('button', { name: /result_reviewer a516681a/ })
  expect(chip).toHaveAttribute('title', expect.stringContaining('task #5'))
  expect(screen.getByRole('button', { name: /task_executor 11111111/ })).toBeInTheDocument()
  expect(document.querySelector('pre')?.textContent).toContain('result_reviewer-a516681a')

  fireEvent.click(chip)
  expect(select).toHaveBeenCalledWith('result_reviewer-a516681a')
})

test('without agent links ids render as plain text', () => {
  // Condition: Markdown outside an AgentLinks provider. Expected: no chip buttons.
  render(<Markdown text="see result_reviewer-a516681a" />)
  expect(screen.queryByRole('button')).toBeNull()
  expect(screen.getByText(/result_reviewer-a516681a/)).toBeInTheDocument()
})
