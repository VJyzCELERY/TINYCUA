import { expect, test } from 'vitest'
import { EVENT_TYPES } from './useEventStream'

test('subscribes to the ask_user question events', () => {
  // EventSource only delivers named events it has a listener for.
  expect(EVENT_TYPES).toContain('question.asked')
  expect(EVENT_TYPES).toContain('question.answered')
})
