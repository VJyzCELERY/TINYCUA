import { describe, expect, test } from 'vitest'
import { averageTps, callTps, formatTps } from './speed'

describe('callTps', () => {
  test('divides output tokens by streaming time', () => {
    expect(callTps(10, 12, 50)).toBe(25)
  })

  test.each([
    ['not watched live', null, 12, 50],
    ['no output tokens', 10, 12, 0],
    ['under 250 ms of streaming', 10, 10.2, 50],
  ])('is null when %s', (_name, start, end, output) => {
    expect(callTps(start, end, output)).toBeNull()
  })
})

test('averageTps skips calls not watched live', () => {
  expect(averageTps([{ tps: 10 }, { tps: null }, { tps: 30 }])).toBe(20)
  expect(averageTps([{ tps: null }])).toBeNull()
})

test('formatTps marks the estimate', () => {
  expect(formatTps(41.6)).toBe('≈ 42 t/s')
  expect(formatTps(null)).toBe('—')
})
