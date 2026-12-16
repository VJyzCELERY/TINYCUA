import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { api } from '../api/client'
import type { ModelProfile } from '../api/types'
import { resetProfileTestProbe } from '../components/settings/ProfileTest'
import { FirstRun } from './FirstRun'

afterEach(() => {
  vi.restoreAllMocks()
  resetProfileTestProbe()
})

test('explains a profile, saves one and leads to the first session', async () => {
  vi.spyOn(api, 'profileTestSupported').mockResolvedValue(true)
  const create = vi.spyOn(api, 'createProfile').mockResolvedValue({ id: 'p1', name: 'Local' } as ModelProfile)
  const onProfileCreated = vi.fn()
  const onNewSession = vi.fn()
  render(<FirstRun onProfileCreated={onProfileCreated} onNewSession={onNewSession} />)
  expect(screen.getByText(/model profile/)).toBeInTheDocument()
  fireEvent.change(screen.getByRole('textbox', { name: 'Name' }), { target: { value: 'Local' } })
  fireEvent.change(screen.getByRole('combobox', { name: /^Model/ }), { target: { value: 'qwen' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save profile' }))
  await waitFor(() => expect(create).toHaveBeenCalled())
  expect(onProfileCreated).toHaveBeenCalled()
  expect(await screen.findByRole('button', { name: 'Test' })).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Start a session' }))
  expect(onNewSession).toHaveBeenCalled()
})
