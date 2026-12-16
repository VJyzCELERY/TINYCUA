import { afterEach, expect, test, vi } from 'vitest'
import { api, isMissingRoute } from './client'

afterEach(() => vi.unstubAllGlobals())

test('an older server that answers the frame list with the app page counts as a missing route', async () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response('<!doctype html>', { headers: { 'Content-Type': 'text/html' } }))))
  const error = await api.sessionFrames('s1').catch((e: unknown) => e)
  expect(isMissingRoute(error)).toBe(true)
})

test('a contract 404 from an existing route is not a missing route', async () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(Response.json({ error: { code: 'not_found', message: 'session not found' } }, { status: 404 }))))
  const error = await api.sessionFrames('s1').catch((e: unknown) => e)
  expect(isMissingRoute(error)).toBe(false)
})

test('attachments are supported when the delete route refuses an empty path', async () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(Response.json({ error: { code: 'invalid_input', message: 'path' } }, { status: 422 }))))
  await expect(api.attachmentsSupported('s1')).resolves.toBe(true)
})

test('attachments are unsupported when the method is not allowed', async () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(Response.json({ detail: 'Method Not Allowed' }, { status: 405 }))))
  await expect(api.attachmentsSupported('s1')).resolves.toBe(false)
})
