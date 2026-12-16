import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { api, ApiError } from '../../api/client'
import type { AgentSummary, FileChange } from '../../api/types'
import { WorkspaceContext } from '../workspaceContext'
import { ChangesPanel } from './ChangesPanel'

afterEach(() => vi.restoreAllMocks())

const change: FileChange = {
  id: 'c1',
  agent_run_id: 'task_executor-0000e1e1',
  path: 'src/a.py',
  diff: ['--- a/src/a.py', '+++ b/src/a.py', '@@ -1,1 +1,1 @@', '-old', '+new'].join('\n'),
  created_at: 0,
  reverted_at: null,
}

const agent = (status: AgentSummary['status']) =>
  ({ id: 'task_executor-0000e1e1', role: 'task_executor', status }) as AgentSummary

function open(status: AgentSummary['status']) {
  vi.spyOn(api, 'listChanges').mockResolvedValue([change])
  const prefill = vi.fn()
  const openTab = vi.fn()
  const dispatch = vi.fn()
  render(
    <WorkspaceContext.Provider value={{ openTab, prefill }}>
      <ChangesPanel sessionId="s1" version={0} agents={{ [change.agent_run_id!]: agent(status) }} dispatch={dispatch} />
    </WorkspaceContext.Provider>,
  )
  return { prefill, openTab, dispatch }
}

async function comment(text: string) {
  fireEvent.click(await screen.findByText('src/a.py'))
  fireEvent.click(screen.getByRole('button', { name: 'Comment on line 1 (+new)' }))
  fireEvent.change(screen.getByRole('textbox', { name: 'Comment' }), { target: { value: text } })
  fireEvent.click(screen.getByRole('button', { name: 'Send comment' }))
}

test('a comment on a live agent change resumes that agent with the quoted line', async () => {
  // Condition: the change's agent is running; the user comments on the added line.
  // Expected: resume with path, line, code and comment; the panel says where it went.
  const control = vi.spyOn(api, 'controlAgent').mockResolvedValue(agent('running'))
  const { prefill, dispatch } = open('running')
  await comment('Use a constant')
  await waitFor(() => expect(control).toHaveBeenCalledWith('task_executor-0000e1e1', 'resume', 'Comment on src/a.py line 1:\n> +new\n\nUse a constant'))
  expect(prefill).not.toHaveBeenCalled()
  expect(dispatch).toHaveBeenCalledWith(expect.objectContaining({ type: 'steer-sent' }))
  expect(await screen.findByText(/Sent to task_executor/)).toBeInTheDocument()
})

test('a comment on an ended agent change drafts it for the main agent and sends nothing', async () => {
  const control = vi.spyOn(api, 'controlAgent').mockRejectedValue(new ApiError(409, 'conflict', 'ended'))
  const { prefill } = open('done')
  await comment('Use a constant')
  await waitFor(() => expect(prefill).toHaveBeenCalledWith('Comment on src/a.py line 1:\n> +new\n\nUse a constant'))
  expect(control).not.toHaveBeenCalled()
  expect(screen.getByText(/drafted for the main agent/)).toBeInTheDocument()
})

test('each change links to the trace of the agent that made it', async () => {
  const { openTab } = open('done')
  fireEvent.click(await screen.findByRole('button', { name: 'Trace of task_executor 0000e1e1' }))
  expect(openTab).toHaveBeenCalledWith('trace', 'task_executor-0000e1e1')
})

test('a scoped tab opens its diff with line counts and an editor link', async () => {
  vi.spyOn(api, 'listChanges').mockResolvedValue([change])
  render(
    <WorkspaceContext.Provider value={{ openTab: vi.fn(), prefill: vi.fn(), workdir: '/w' }}>
      <ChangesPanel sessionId="s1" version={0} path="src/a.py" />
    </WorkspaceContext.Provider>,
  )
  expect(await screen.findByLabelText('Diff')).toBeVisible()
  expect(screen.getByLabelText('1 added, 1 removed')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Open src/a.py in VS Code' })).toHaveAttribute('href', 'vscode://file/w/src/a.py')
})
