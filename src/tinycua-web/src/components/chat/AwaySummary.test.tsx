import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { api } from '../../api/client'
import type { FileChange, StreamEvent } from '../../api/types'
import { readSeen, writeSeen } from '../../state/away'
import { AwaySummary } from './AwaySummary'

beforeEach(() => localStorage.clear())
afterEach(() => vi.restoreAllMocks())

const finished = (seq: number, status: string): StreamEvent => ({
  seq,
  session_id: 's1',
  agent_run_id: 'information_digester-0000aaaa',
  type: 'worker.finished',
  payload: { worker_id: 'information_digester-0000aaaa', status, summary: 'Found the port' },
  created_at: 200,
})

test('lists what happened after the last seen point and Dismiss moves the point', async () => {
  // Condition: seen up to seq 5; a worker finished at seq 7 and one file changed after.
  // Expected: the summary lists both; Dismiss hides it and stores seq 7.
  writeSeen('s1', { seq: 5, at: 100 })
  vi.spyOn(api, 'listChanges').mockResolvedValue([{ id: 'c', created_at: 150 } as FileChange])
  render(<AwaySummary sessionId="s1" events={[finished(3, 'done'), finished(7, 'done')]} lastSeq={7} lastAt={200} pendingIds={new Set()} />)
  const region = screen.getByRole('region', { name: 'Since you were away' })
  expect(region).toHaveTextContent('finished')
  expect(await screen.findByRole('button', { name: '1 new file change' })).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }))
  expect(screen.queryByRole('region', { name: 'Since you were away' })).toBeNull()
  expect(readSeen('s1')).toEqual({ seq: 7, at: 200 })
})

test('nothing new: no summary, and the seen point follows the stream without going back', async () => {
  // Condition: seen up to seq 9; the stream is replaying (lastSeq 4), then catches up to 10.
  // Expected: no summary; the point stays 9 during replay and becomes 10 after.
  writeSeen('s1', { seq: 9, at: 100 })
  vi.spyOn(api, 'listChanges').mockResolvedValue([])
  const { rerender } = render(<AwaySummary sessionId="s1" events={[]} lastSeq={4} lastAt={50} pendingIds={new Set()} />)
  expect(readSeen('s1')?.seq).toBe(9)
  rerender(<AwaySummary sessionId="s1" events={[]} lastSeq={10} lastAt={300} pendingIds={new Set()} />)
  await waitFor(() => expect(readSeen('s1')?.seq).toBe(10))
  expect(screen.queryByRole('region')).toBeNull()
})
