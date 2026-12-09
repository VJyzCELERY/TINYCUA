import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { api } from '../../api/client'
import type { Settings } from '../../api/types'
import { SettingsDialog } from './SettingsDialog'

afterEach(() => vi.restoreAllMocks())

const settings: Settings = {
  max_parallel_llm: 1,
  searxng_url: null,
  allow_private_fetch: false,
  retention_days: 7,
  retention_max_gb: 2,
  max_iterations: 50,
  max_fix_rounds: 3,
}

test('edits max agent iterations with a no-limit hint', async () => {
  // Condition: the dialog loads settings; the user sets max iterations to 0 and saves.
  // Expected: the field shows the stored value and the "0 = no limit" hint; save sends 0.
  vi.spyOn(api, 'getSettings').mockResolvedValue(settings)
  const put = vi.spyOn(api, 'putSettings').mockImplementation((s) => Promise.resolve({ ...settings, ...s }))
  render(<SettingsDialog profiles={[]} onProfilesChanged={vi.fn()} onClose={vi.fn()} />)

  const input = await screen.findByLabelText(/Max agent iterations/)
  expect(input).toHaveValue(50)
  expect(screen.getByText(/LLM turns per agent run.*0 = no limit/)).toBeInTheDocument()
  fireEvent.change(input, { target: { value: '0' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save settings' }))

  await waitFor(() => expect(put).toHaveBeenCalledWith(expect.objectContaining({ max_iterations: 0 })))
  expect(await screen.findByRole('status')).toHaveTextContent('Saved')
})

test('edits the fix-round limit', async () => {
  // Condition: the dialog loads settings (3 fix rounds); the user sets 0 and saves.
  // Expected: the field shows 3 and save sends max_fix_rounds 0.
  vi.spyOn(api, 'getSettings').mockResolvedValue(settings)
  const put = vi.spyOn(api, 'putSettings').mockImplementation((s) => Promise.resolve({ ...settings, ...s }))
  render(<SettingsDialog profiles={[]} onProfilesChanged={vi.fn()} onClose={vi.fn()} />)

  const input = await screen.findByLabelText(/Max fix rounds per task/)
  expect(input).toHaveValue(3)
  fireEvent.change(input, { target: { value: '0' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save settings' }))

  await waitFor(() => expect(put).toHaveBeenCalledWith(expect.objectContaining({ max_fix_rounds: 0 })))
})
