import { act, renderHook } from '@testing-library/react'
import { afterEach, expect, test } from 'vitest'
import { readPref, setPref, usePref } from './prefs'

afterEach(() => localStorage.clear())

test('falls back to the default for missing or unknown values', () => {
  expect(readPref('detail')).toBe('normal')
  localStorage.setItem('tinycua-chat-detail', 'loud')
  expect(readPref('detail')).toBe('normal')
  expect(readPref('showTps')).toBe('on')
  expect(readPref('notify')).toBe('off')
})

test('a change reaches every user without a reload', () => {
  const a = renderHook(() => usePref('showTps'))
  const b = renderHook(() => usePref('showTps'))
  act(() => setPref('showTps', 'off'))
  expect(a.result.current[0]).toBe('off')
  expect(b.result.current[0]).toBe('off')
  expect(localStorage.getItem('tinycua-show-tps')).toBe('off')
})
