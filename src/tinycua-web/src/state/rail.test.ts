import { describe, expect, test } from 'vitest'
import type { Session } from '../api/types'
import { dayGroups, filterSessions, nextRailStatus, relativeTime, toMs } from './rail'

const DAY = 86_400
function session(id: string, updated: number): Session {
  return { id, title: id, workdir: '/w', model_profile_id: null, approval_mode: 'ask', created_at: updated, updated_at: updated }
}

describe('time', () => {
  test('reads backend seconds and millisecond values', () => {
    expect(toMs(1_700_000_000)).toBe(1_700_000_000_000)
    expect(toMs(1_700_000_000_000)).toBe(1_700_000_000_000)
    expect(toMs('2026-01-01T00:00:00Z')).toBe(Date.parse('2026-01-01T00:00:00Z'))
  })

  test('relative under an hour, absolute after', () => {
    const now = Date.parse('2026-12-13T12:00:00')
    expect(relativeTime(now / 1000 - 30, now)).toBe('now')
    expect(relativeTime(now / 1000 - 300, now)).toBe('5m')
    expect(relativeTime(now / 1000 - 7200, now)).toMatch(/\d/)
  })
})

describe('dayGroups', () => {
  test('groups by Today, Yesterday and earlier dates, newest first', () => {
    const now = Date.parse('2026-12-13T12:00:00')
    const t = now / 1000
    const groups = dayGroups([session('old', t - 5 * DAY), session('today', t - 60), session('yest', t - DAY)], now)
    expect(groups.map((g) => g.label)).toEqual(['Today', 'Yesterday', expect.any(String)])
    expect(groups[0].sessions.map((s) => s.id)).toEqual(['today'])
  })
})

describe('filterSessions', () => {
  const sessions = [session('a', 1), session('b', 2), session('c', 3), session('d', 4)]
  const status = {
    a: { pending: 2, live: 1 },
    b: { pending: 0, live: 1 },
    c: { pending: 0, live: 0 },
  }

  test.each([
    ['all', ['a', 'b', 'c', 'd']],
    ['need', ['a']],
    ['live', ['a', 'b']],
    ['ended', ['c']],
  ] as const)('%s', (filter, ids) => {
    expect(filterSessions(sessions, status, filter).map((s) => s.id)).toEqual(ids)
  })
})

describe('nextRailStatus', () => {
  test('marks a session finished when its last live agent stops', () => {
    expect(nextRailStatus({ pending: 0, live: 1 }, { pending: 0, live: 0 })).toEqual({ pending: 0, live: 0, finished: true })
  })

  test('keeps the finished mark across later polls', () => {
    expect(nextRailStatus({ pending: 0, live: 0, finished: true }, { pending: 0, live: 0 }).finished).toBe(true)
  })

  test('a new run or a pending approval clears the finished mark', () => {
    expect(nextRailStatus({ pending: 0, live: 0, finished: true }, { pending: 0, live: 1 }).finished).toBe(false)
    expect(nextRailStatus({ pending: 0, live: 1 }, { pending: 1, live: 0 }).finished).toBe(false)
  })

  test('a session first seen idle is not finished', () => {
    expect(nextRailStatus(undefined, { pending: 0, live: 0 }).finished).toBe(false)
  })
})
