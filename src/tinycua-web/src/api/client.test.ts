import { afterEach, describe, expect, test, vi } from 'vitest'
import { api, ApiError } from './client'

function mockFetch(response: Response | Error) {
  const fn = vi.fn(() =>
    response instanceof Error ? Promise.reject(response) : Promise.resolve(response),
  )
  vi.stubGlobal('fetch', fn)
  return fn
}

afterEach(() => vi.unstubAllGlobals())

describe('api client', () => {
  test('sends JSON bodies and parses JSON responses', async () => {
    const fetchMock = mockFetch(Response.json({ reply: null, main_id: 'm1' }))
    await expect(api.sendMessage('s 1', 'hi')).resolves.toEqual({ reply: null, main_id: 'm1' })
    expect(fetchMock).toHaveBeenCalledWith('/api/sessions/s%201/messages', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: '{"text":"hi"}',
    })
  })

  test('raises ApiError with the contract error code and message', async () => {
    // Condition: 409 with {"error": {...}} body. Expected: code + message kept.
    mockFetch(Response.json({ error: { code: 'conflict', message: 'File changed since' } }, { status: 409 }))
    const error = await api.revertChange('c1').catch((e: unknown) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error).toMatchObject({ status: 409, code: 'conflict', message: 'File changed since' })
  })

  test.each([
    ['non-JSON error body', new Response('<html>', { status: 502 }), 502, 'http_error'],
    ['network failure', new TypeError('Failed to fetch'), 0, 'network'],
  ])('falls back to a safe error for %s', async (_name, response, status, code) => {
    mockFetch(response)
    const error = await api.listSessions().catch((e: unknown) => e)
    expect(error).toMatchObject({ status, code })
    expect((error as Error).message).not.toMatch(/html|Failed to fetch/)
  })

  test('returns undefined for 204 responses', async () => {
    mockFetch(new Response(null, { status: 204 }))
    await expect(api.deleteProfile('p1')).resolves.toBeUndefined()
  })
})
