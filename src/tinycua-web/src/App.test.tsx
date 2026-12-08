import { render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import App from './App'

afterEach(() => vi.unstubAllGlobals())

test('renders the shell with sessions from the API', async () => {
  vi.stubGlobal('fetch', vi.fn((url: string) =>
    Promise.resolve(Response.json(url === '/api/sessions'
      ? [{ id: 's1', title: 'Fix bug', workdir: '/w', model_profile_id: null, approval_mode: 'ask', created_at: 0, updated_at: 0 }]
      : [])),
  ))
  render(<App />)
  expect(screen.getByRole('heading', { name: 'TinyCUA' })).toBeInTheDocument()
  expect(await screen.findByRole('button', { name: 'Fix bug' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: '+ New session' })).toBeInTheDocument()
})
