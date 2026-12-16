import { expect, test } from 'vitest'
import { queueReducer, type QueueState } from './messageQueue'

const empty: QueueState = { items: [], nextId: 1 }

test('enqueues in order with stable local ids', () => {
  let s = queueReducer(empty, { type: 'enqueue', text: 'one' })
  s = queueReducer(s, { type: 'enqueue', text: 'two' })
  expect(s.items).toEqual([
    { localId: 1, text: 'one' },
    { localId: 2, text: 'two' },
  ])
})

test('edits and removes entries by id', () => {
  let s = queueReducer(empty, { type: 'enqueue', text: 'one' })
  s = queueReducer(s, { type: 'enqueue', text: 'two' })
  s = queueReducer(s, { type: 'edit', localId: 1, text: 'uno' })
  s = queueReducer(s, { type: 'remove', localId: 2 })
  expect(s.items).toEqual([{ localId: 1, text: 'uno' }])
})

test('shift takes the oldest entry', () => {
  let s = queueReducer(empty, { type: 'enqueue', text: 'one' })
  s = queueReducer(s, { type: 'enqueue', text: 'two' })
  s = queueReducer(s, { type: 'shift' })
  expect(s.items.map((i) => i.text)).toEqual(['two'])
})

test('ignores blank text', () => {
  expect(queueReducer(empty, { type: 'enqueue', text: '  ' }).items).toEqual([])
})
