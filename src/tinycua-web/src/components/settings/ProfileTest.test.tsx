import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { api } from '../../api/client'
import { ProfileTest, resetProfileTestProbe } from './ProfileTest'

afterEach(() => {
  vi.restoreAllMocks()
  resetProfileTestProbe()
})

test('runs the test and shows both checks as text', async () => {
  vi.spyOn(api, 'profileTestSupported').mockResolvedValue(true)
  vi.spyOn(api, 'testProfile').mockResolvedValue({
    chat: { ok: true, latency_ms: 120, error: null },
    tool_call: { ok: false, latency_ms: 300, error: { code: 'no_tool_call', message: 'The model answered without a tool call' } },
  })
  render(<ProfileTest profileId="p1" />)
  fireEvent.click(await screen.findByRole('button', { name: 'Test' }))
  const results = await screen.findByRole('list', { name: 'Test results' })
  expect(results).toHaveTextContent('Model answers: Pass · 120 ms')
  expect(results).toHaveTextContent('Tool calls: Fail · 300 ms · The model answered without a tool call')
})

test('is hidden when the server has no test route', async () => {
  const probe = vi.spyOn(api, 'profileTestSupported').mockResolvedValue(false)
  const { container } = render(<ProfileTest profileId="p1" />)
  await vi.waitFor(() => expect(probe).toHaveBeenCalled())
  expect(container).toBeEmptyDOMElement()
})

test('the result clears when the profile is edited', async () => {
  vi.spyOn(api, 'profileTestSupported').mockResolvedValue(true)
  vi.spyOn(api, 'testProfile').mockResolvedValue({
    chat: { ok: true, latency_ms: 1, error: null },
    tool_call: { ok: null, latency_ms: null, error: null },
  })
  const { rerender } = render(<ProfileTest profileId="p1" version={1} />)
  fireEvent.click(await screen.findByRole('button', { name: 'Test' }))
  expect((await screen.findByText(/Tool calls:/)).closest('li')).toHaveTextContent('Not run')
  rerender(<ProfileTest profileId="p1" version={2} />)
  expect(screen.queryByRole('list', { name: 'Test results' })).toBeNull()
})
