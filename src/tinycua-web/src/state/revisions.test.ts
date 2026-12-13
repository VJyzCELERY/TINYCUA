import { describe, expect, test } from 'vitest'
import { changedLines, goalHistory, rememberGoal, revisionOf } from './revisions'

describe('revisionOf', () => {
  test.each([
    [0, 'White'],
    [1, 'Blue'],
    [2, 'Pink'],
    [3, 'Yellow'],
    [4, 'Green'],
    [5, 'Goldenrod'],
    [6, 'Buff'],
    [7, 'Salmon'],
    [8, 'Cherry'],
  ])('version %i is %s', (version, name) => {
    expect(revisionOf(version).name).toBe(name)
  })

  test('wraps past v8 as a double revision, skipping white', () => {
    expect(revisionOf(9).name).toBe('Double Blue')
    expect(revisionOf(9).colour).toBe(revisionOf(1).colour)
    expect(revisionOf(16).name).toBe('Double Cherry')
    expect(revisionOf(17).name).toBe('Triple Blue')
  })

  test('treats a missing or negative version as v0', () => {
    expect(revisionOf(null).name).toBe('White')
    expect(revisionOf(-3).name).toBe('White')
  })
})

describe('changedLines', () => {
  test('marks only lines that differ from the previous text', () => {
    const before = 'Build the app\nUse React\nShip it'
    const after = 'Build the app\nUse Vue\nShip it\nWrite docs'
    expect([...changedLines(before, after)]).toEqual([1, 3])
  })

  test('marks nothing for identical text', () => {
    expect(changedLines('a\nb', 'a\nb').size).toBe(0)
  })

  test('keeps unchanged lines unmarked when lines are inserted above them', () => {
    expect([...changedLines('a\nb', 'x\na\nb')]).toEqual([0])
  })
})

describe('goal cache', () => {
  test('remembers each version text seen and lists them ascending', () => {
    rememberGoal('w-cache', 1, 'one')
    rememberGoal('w-cache', 0, 'zero')
    rememberGoal('w-cache', 1, 'one again')
    expect(goalHistory('w-cache')).toEqual([
      { version: 0, goal: 'zero' },
      { version: 1, goal: 'one again' },
    ])
  })

  test('is empty for an unknown worker', () => {
    expect(goalHistory('w-unknown')).toEqual([])
  })
})
