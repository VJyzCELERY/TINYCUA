import { afterEach, describe, expect, test } from 'vitest'
import { focusNextApproval } from './approvalJump'

function card(id: string): HTMLElement {
  const el = document.createElement('section')
  el.dataset.pendingApproval = id
  el.tabIndex = -1
  document.body.append(el)
  return el
}

afterEach(() => document.body.replaceChildren())

describe('focusNextApproval', () => {
  test('focuses the oldest pending approval, then the next, then wraps', () => {
    // Condition: two pending cards in conversation (DOM) order.
    // Expected: first jump focuses the older card, then the newer, then the older again.
    const older = card('a1')
    const newer = card('a2')
    expect(focusNextApproval()).toBe(true)
    expect(document.activeElement).toBe(older)
    focusNextApproval()
    expect(document.activeElement).toBe(newer)
    focusNextApproval()
    expect(document.activeElement).toBe(older)
  })

  test('does nothing without a pending approval', () => {
    expect(focusNextApproval()).toBe(false)
    expect(document.activeElement).toBe(document.body)
  })
})
