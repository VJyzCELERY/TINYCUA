import { afterEach, describe, expect, test } from 'vitest'
import { focusNextApproval, isApprovalShortcut } from './approvalJump'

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

describe('isApprovalShortcut', () => {
  const key = (over: Partial<KeyboardEvent> = {}) =>
    ({ key: 'a', metaKey: false, ctrlKey: false, altKey: false, target: document.body, ...over }) as KeyboardEvent

  test('plain A outside fields is the shortcut', () => {
    expect(isApprovalShortcut(key())).toBe(true)
    expect(isApprovalShortcut(key({ key: 'A' }))).toBe(true)
  })

  test.each(['input', 'textarea', 'select'])('typing in a %s is not the shortcut', (tag) => {
    const field = document.createElement(tag)
    document.body.append(field)
    expect(isApprovalShortcut(key({ target: field }))).toBe(false)
  })

  test('editable content is not the shortcut', () => {
    const editor = document.createElement('div')
    editor.contentEditable = 'true'
    document.body.append(editor)
    expect(isApprovalShortcut(key({ target: editor }))).toBe(false)
  })

  test.each(['metaKey', 'ctrlKey', 'altKey'])('A with %s is not the shortcut', (mod) => {
    expect(isApprovalShortcut(key({ [mod]: true }))).toBe(false)
  })

  test('an open modal dialog blocks the shortcut', () => {
    const dialog = document.createElement('div')
    dialog.setAttribute('aria-modal', 'true')
    document.body.append(dialog)
    expect(isApprovalShortcut(key())).toBe(false)
  })

  test('other keys are not the shortcut', () => {
    expect(isApprovalShortcut(key({ key: 'b' }))).toBe(false)
  })
})
